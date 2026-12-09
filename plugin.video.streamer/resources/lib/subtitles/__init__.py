# -*- coding: utf-8 -*-
"""Bulgarian subtitles for the video Streamer is playing.

search(ctx, fps)              -> ranked candidates (each with 'score', 'reasons' and 'exact')
download(cand, ctx, fps, dir) -> path of a ready UTF-8 subtitle file, or None

ctx is release.build_context(...). Pure Python, no Kodi imports.
"""
import os
import re
import threading

from . import match, textsub
from .release import build_context  # noqa: F401  (re-exported)
from .sources import SOURCES

LOG = None  # set by the caller to a function(msg) for diagnostics


def _log(msg):
    if LOG:
        LOG(msg)


DEFAULT_SOURCES = ("sab", "unacs", "subsbg")


def search(ctx, fps=None, sources=DEFAULT_SOURCES):
    results = []
    errors = []

    def run(cls):
        try:
            results.extend(cls().search(ctx))
        except Exception as e:  # one broken site must not hide the others
            errors.append("%s: %r" % (cls.name, e))

    threads = [threading.Thread(target=run, args=(SOURCES[s],)) for s in sources if s in SOURCES]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    for e in errors:
        _log("subtitle search failed: " + e)

    ranked = []
    for cand in results:
        scored = match.score(cand, ctx, fps)
        if scored is None:
            continue
        cand["score"], cand["reasons"], cand["exact"] = scored
        ranked.append(cand)
    ranked.sort(key=lambda c: c["score"], reverse=True)
    _log("subtitles: %d found, %d match (%s)" % (len(results), len(ranked), ", ".join(
        "%s=%.0f" % (c["id"], c["score"]) for c in ranked[:5])))
    return ranked


def download(cand, ctx, fps, dest_dir):
    """Fetch the candidate, choose the file for this video, convert to UTF-8. Path or None."""
    src = SOURCES[cand["source"]]()
    entries = src.entries(cand)
    if not entries:
        _log("subtitles: %s has no usable files" % cand["id"])
        return None
    by_name = dict(entries)
    name = match.pick_file(list(by_name), ctx)
    if not name:
        _log("subtitles: %s has no file for this episode: %s" % (cand["id"], list(by_name)))
        return None
    converted = textsub.to_kodi(name, by_name[name](), cand.get("fps") or fps)
    if not converted:
        _log("subtitles: %s: unknown format %s" % (cand["id"], name))
        return None
    ext, text = converted
    if not os.path.isdir(dest_dir):
        os.makedirs(dest_dir)
    stem = re.sub(r'[\\/:*?"<>|]+', "_", os.path.splitext(ctx["file"])[0] or "video")[:120]
    path = os.path.join(dest_dir, "%s.bg.%s" % (stem, ext))
    with open(path, "w", encoding="utf-8-sig", newline="\n") as fh:
        fh.write(text)
    return path


def best(ctx, fps, dest_dir, sources=DEFAULT_SOURCES, tries=4):
    """Search and download the best candidate that works. (path, candidate) or (None, None)."""
    for cand in search(ctx, fps, sources)[:tries]:
        try:
            path = download(cand, ctx, fps, dest_dir)
        except Exception as e:
            _log("subtitles: download %s failed: %r" % (cand["id"], e))
            continue
        if path:
            return path, cand
    return None, None


def is_exact(cand):
    return cand.get("exact", False)
